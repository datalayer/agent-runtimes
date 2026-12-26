# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The UI plugins a builder defines in the Studio, without code: an agent's ``custom_ui``.

Data only, never code: a definition is a few words, dotted paths into a tool's
result and the turns a click sends in the person's name. No HTML, no Markdown
link, no address. Each definition is checked by the rules the page draws it by
(``agents/plugins/custom-ui/customUi.ts``, ``validateCustomUi``), in the same
sentences, so that a spec the page would refuse is refused here first.

- ``message``: a card shown with ``tool``'s result, its ``fields`` and ``actions``;
- ``button``: a button at its ``placement`` that sends ``send`` as the person's turn;
- ``indicator``: a chip at its ``placement`` with the value at ``path`` of ``tool``'s
  latest result.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

#: The kinds of custom UI.
CUSTOM_UI_KINDS = ("message", "button", "indicator")

#: How a value may be shown.
CUSTOM_UI_FORMATS = ("text", "number", "money", "percent", "date")

#: Where a button or an indicator may go.
CUSTOM_UI_PLACEMENTS = ("header", "toolbar", "footer")

#: The octicons a button or an indicator may show, by their octicon names.
CUSTOM_UI_ICONS = (
    "alert",
    "bell",
    "briefcase",
    "calendar",
    "check",
    "check-circle",
    "clock",
    "comment",
    "credit-card",
    "database",
    "file",
    "globe",
    "graph",
    "heart",
    "inbox",
    "info",
    "list-unordered",
    "location",
    "package",
    "paper-airplane",
    "people",
    "person",
    "rocket",
    "search",
    "shield-check",
    "star",
    "sync",
    "tag",
    "tasklist",
    "trophy",
    "x-circle",
    "zap",
)

#: The limits of a definition.
CUSTOM_UI_LIMITS = {
    "per_agent": 12,
    "name": 60,
    "label": 60,
    "fields": 12,
    "actions": 3,
    "send": 2000,
    "path": 200,
    "tool": 128,
}

CustomUiFormat = Literal["text", "number", "money", "percent", "date"]
CustomUiPlacement = Literal["header", "toolbar", "footer"]
CustomUiIcon = Literal[
    "alert",
    "bell",
    "briefcase",
    "calendar",
    "check",
    "check-circle",
    "clock",
    "comment",
    "credit-card",
    "database",
    "file",
    "globe",
    "graph",
    "heart",
    "inbox",
    "info",
    "list-unordered",
    "location",
    "package",
    "paper-airplane",
    "people",
    "person",
    "rocket",
    "search",
    "shield-check",
    "star",
    "sync",
    "tag",
    "tasklist",
    "trophy",
    "x-circle",
    "zap",
]

_ID = re.compile(r"^[a-z][a-z0-9-]{1,47}$")
_TOOL = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]*$")
_STEP = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_-]*|0|[1-9][0-9]*)$")
_FORBIDDEN_STEPS = {"__proto__", "prototype", "constructor"}
_TEMPLATE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")

_KEYS: Dict[str, Sequence[str]] = {
    "message": ("id", "kind", "name", "tool", "fields", "actions"),
    "button": ("id", "kind", "name", "icon", "send", "placement"),
    "indicator": ("id", "kind", "name", "tool", "icon", "path", "format", "placement"),
}
_FIELD_KEYS = ("label", "path", "format")
_ACTION_KEYS = ("label", "send")


def _js(value: Any) -> str:
    """A value as the page's sentence says it (``JSON.stringify``)."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def is_custom_ui_path(path: Any) -> bool:
    """Whether a dotted path (``total``, ``invoice.amount``, ``items.0.name``) is one a custom UI reads."""
    if not isinstance(path, str) or not path or len(path) > CUSTOM_UI_LIMITS["path"]:
        return False
    return all(
        _STEP.match(step) and step not in _FORBIDDEN_STEPS for step in path.split(".")
    )


def _unsafe_words(value: str) -> Optional[str]:
    """What a builder's words may not hold; None when they are plain words."""
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
        return "a control character"
    if re.search(r"<\s*/?\s*[A-Za-z!?]", value):
        return "HTML"
    if re.search(r"\]\s*\(|\]\s*\[|!\[", value):
        return "a Markdown link"
    if (
        re.search(r"[A-Za-z][A-Za-z0-9+.-]*://", value)
        or re.search(r"\bwww\.", value, re.IGNORECASE)
        or re.search(
            r"\b(?:javascript|data|vbscript|file|mailto):", value, re.IGNORECASE
        )
    ):
        return "an address"
    return None


def _words_problems(named: str, what: str, value: Any, most: int) -> List[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{named} has no {what}."]
    if len(value) > most:
        return [f"{named}'s {what} is {len(value)} characters long: at most {most}."]
    unsafe = _unsafe_words(value)
    return [f"{named}'s {what} holds {unsafe}: plain words only."] if unsafe else []


def _format_problems(named: str, value: Any) -> List[str]:
    if value in CUSTOM_UI_FORMATS:
        return []
    return [
        f"{named} shows a value as {_js(value)}: as {', '.join(CUSTOM_UI_FORMATS)}."
    ]


def _send_problems(named: str, send: Any, filled: bool) -> List[str]:
    if not isinstance(send, str) or not send.strip():
        return [f"{named} sends no turn."]
    if len(send) > CUSTOM_UI_LIMITS["send"]:
        return [
            f"{named}'s turn is {len(send)} characters long: at most {CUSTOM_UI_LIMITS['send']}."
        ]
    problems: List[str] = []
    unsafe = _unsafe_words(send)
    if unsafe:
        problems.append(f"{named}'s turn holds {unsafe}: plain words only.")
    if not filled:
        if "{{" in send or "}}" in send:
            problems.append(
                f"{named} is a button: its turn is filled from nothing, and says no {{{{path}}}}."
            )
        return problems
    for path in _TEMPLATE.findall(send):
        if not is_custom_ui_path(path):
            problems.append(
                f"{named}'s turn fills {{{{{path}}}}}, which is not a dotted path into the result."
            )
    rest = _TEMPLATE.sub("", send)
    if "{{" in rest or "}}" in rest:
        problems.append(
            f"{named}'s turn has a {{{{ or a }}}} that opens or closes no {{{{path}}}}."
        )
    return problems


def _message_problems(named: str, entry: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    fields = entry.get("fields", [])
    if fields is None:
        fields = []
    if not isinstance(fields, list):
        problems.append(f"{named}'s fields are not a list.")
    else:
        if len(fields) > CUSTOM_UI_LIMITS["fields"]:
            problems.append(
                f"{named} shows {len(fields)} fields: at most {CUSTOM_UI_LIMITS['fields']}."
            )
        for index, field in enumerate(fields):
            at = f"{named}'s field #{index + 1}"
            if not isinstance(field, dict):
                problems.append(f"{at} is not a field: a label and a path.")
                continue
            for key in field:
                if key not in _FIELD_KEYS:
                    problems.append(
                        f"{at} says `{key}`, which a field does not take: {', '.join(_FIELD_KEYS)}."
                    )
            problems += _words_problems(
                at, "label", field.get("label"), CUSTOM_UI_LIMITS["label"]
            )
            if not is_custom_ui_path(field.get("path")):
                problems.append(
                    f"{at} names no valid path: a dotted path into the result, "
                    "such as total, invoice.amount or items.0.name."
                )
            if field.get("format") is not None:
                problems += _format_problems(at, field["format"])
    actions = entry.get("actions", [])
    if actions is None:
        actions = []
    if not isinstance(actions, list):
        problems.append(f"{named}'s actions are not a list.")
    else:
        if len(actions) > CUSTOM_UI_LIMITS["actions"]:
            problems.append(
                f"{named} offers {len(actions)} actions: at most {CUSTOM_UI_LIMITS['actions']}."
            )
        for index, action in enumerate(actions):
            at = f"{named}'s action #{index + 1}"
            if not isinstance(action, dict):
                problems.append(
                    f"{at} is not an action: a label and the turn it sends."
                )
                continue
            for key in action:
                if key not in _ACTION_KEYS:
                    problems.append(
                        f"{at} says `{key}`, which an action does not take: {', '.join(_ACTION_KEYS)}."
                    )
            problems += _words_problems(
                at, "label", action.get("label"), CUSTOM_UI_LIMITS["label"]
            )
            problems += _send_problems(at, action.get("send"), True)
    return problems


def custom_ui_problems(value: Any) -> List[str]:
    """What is wrong with an agent's custom UIs, each a sentence naming the definition.

    Refused: a list that is not one or holds more than 12, a key its kind does not
    take, an unknown kind, a bad or repeated id, a name or a label empty or too long,
    words holding HTML, a Markdown link or an address, a tool, a path or a send
    missing where its kind needs it, a path that is not a dotted one, a ``{{path}}``
    in a button's turn, an icon off the list, a format or a placement that is not
    one, more than 12 fields or 3 actions, two message cards for one tool.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        return ["`custom_ui` lists custom UIs: it is not a list."]
    problems: List[str] = []
    if len(value) > CUSTOM_UI_LIMITS["per_agent"]:
        problems.append(
            f"An agent has at most {CUSTOM_UI_LIMITS['per_agent']} custom UIs: "
            f"this one has {len(value)}."
        )
    seen: set = set()
    cards: Dict[str, str] = {}
    for index, entry in enumerate(value):
        if not isinstance(entry, dict):
            problems.append(
                f"The custom UI #{index + 1} is not a definition: {_js(entry)}."
            )
            continue
        given_id = entry.get("id")
        ui_id: str = given_id if isinstance(given_id, str) else ""
        named = f"The custom UI {ui_id!r}" if ui_id else f"The custom UI #{index + 1}"
        if not _ID.match(ui_id):
            problems.append(
                f"{named} has no valid id: lower-case letters, digits and hyphens, "
                "a letter first, 2 to 48 characters."
            )
        elif ui_id in seen:
            problems.append(f"The custom UI {ui_id!r} is defined twice.")
        else:
            seen.add(ui_id)
        kind = entry.get("kind")
        if kind not in CUSTOM_UI_KINDS:
            problems.append(
                f"{named} is of no kind: message, button or indicator, not {_js(kind)}."
            )
            continue
        allowed = _KEYS[kind]
        for key in entry:
            if key not in allowed:
                problems.append(
                    f"{named} says `{key}`, which a {kind} does not take: {', '.join(allowed)}."
                )
        problems += _words_problems(
            named, "name", entry.get("name"), CUSTOM_UI_LIMITS["name"]
        )
        tool = entry.get("tool")
        if kind in ("message", "indicator"):
            if (
                not isinstance(tool, str)
                or not tool
                or len(tool) > CUSTOM_UI_LIMITS["tool"]
                or not _TOOL.match(tool)
            ):
                problems.append(
                    f"{named} names no tool whose result it reads: a tool's name, as the agent calls it."
                )
        if kind == "message":
            problems += _message_problems(named, entry)
            if isinstance(tool, str) and tool:
                if tool in cards:
                    problems.append(
                        f"{named} draws the result of {tool}, which {cards[tool]} draws already: "
                        "one message card per tool."
                    )
                else:
                    cards[tool] = named[0].lower() + named[1:]
        if kind == "button":
            problems += _send_problems(named, entry.get("send"), False)
        if kind == "indicator":
            if not is_custom_ui_path(entry.get("path")):
                problems.append(
                    f"{named} names no valid path to the value it shows: a dotted path into "
                    "the result, such as total, invoice.amount or items.0.name."
                )
            if entry.get("format") is not None:
                problems += _format_problems(named, entry["format"])
        if kind in ("button", "indicator"):
            icon = entry.get("icon")
            if icon is not None and icon not in CUSTOM_UI_ICONS:
                problems.append(
                    f"{named} shows the icon {_js(icon)}, which is not one of "
                    f"{', '.join(CUSTOM_UI_ICONS)}."
                )
            placement = entry.get("placement")
            if placement is not None and placement not in CUSTOM_UI_PLACEMENTS:
                problems.append(
                    f"{named} goes in the chat's header, toolbar or footer, not {_js(placement)}."
                )
    return problems


class CustomUiField(BaseModel):
    """A field of a custom message card: a label and the value at ``path`` of the tool's result."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=60, description="What it is called")
    path: str = Field(
        min_length=1,
        max_length=200,
        description="A dotted path into the tool's result: `total`, `invoice.amount`, `items.0.name`",
    )
    format: Optional[CustomUiFormat] = Field(
        default=None, description="How the value is shown; as text when unsaid"
    )


class CustomUiAction(BaseModel):
    """A button of a custom message card: the turn it sends in the person's name."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=60, description="What the button says")
    send: str = Field(
        min_length=1,
        max_length=2000,
        description="The turn it sends in the person's name, each `{{path}}` filled from the result as plain text",
    )


class CustomUi(BaseModel):
    """A UI plugin its builder defined in the Studio, without code: data only."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(
        pattern=r"^[a-z][a-z0-9-]{1,47}$", description="Its id, unique within the agent"
    )
    kind: Literal["message", "button", "indicator"] = Field(
        description="`message` (a card with a tool's result), `button` or `indicator`"
    )
    name: str = Field(min_length=1, max_length=60, description="What it is called")
    tool: Optional[str] = Field(
        default=None,
        description="Message and indicator: the tool whose result it reads",
    )
    fields: Optional[List[CustomUiField]] = Field(
        default=None,
        max_length=12,
        description="Message: the values it shows, up to 12",
    )
    actions: Optional[List[CustomUiAction]] = Field(
        default=None, max_length=3, description="Message: its buttons, up to 3"
    )
    icon: Optional[CustomUiIcon] = Field(
        default=None, description="Button and indicator: an octicon of the fixed list"
    )
    send: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Button: the turn it sends in the person's name, with no `{{path}}`",
    )
    path: Optional[str] = Field(
        default=None, max_length=200, description="Indicator: the value it shows"
    )
    format: Optional[CustomUiFormat] = Field(
        default=None, description="Indicator: how the value is shown"
    )
    placement: Optional[CustomUiPlacement] = Field(
        default=None,
        description="Button and indicator: `header` by default for an indicator, `toolbar` for a button",
    )


def checked_custom_ui(value: Any) -> Any:
    """The custom UIs as written, once the rules find nothing wrong; else a ValueError saying each problem."""
    problems = custom_ui_problems(value)
    if problems:
        raise ValueError(" ".join(problems))
    return [] if value is None else value


__all__ = [
    "CUSTOM_UI_FORMATS",
    "CUSTOM_UI_ICONS",
    "CUSTOM_UI_KINDS",
    "CUSTOM_UI_LIMITS",
    "CUSTOM_UI_PLACEMENTS",
    "CustomUi",
    "CustomUiAction",
    "CustomUiField",
    "checked_custom_ui",
    "custom_ui_problems",
    "is_custom_ui_path",
]
