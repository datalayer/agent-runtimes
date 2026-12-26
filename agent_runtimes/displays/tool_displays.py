# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A tool's display, drawn in the terminal.

A tool may answer with something meant to be *shown* to the person rather
than read by the model alone:

- a card: an answer whose ``shown`` names its kind (``invoices``,
  ``trial-balance``, ``basket``…), the seed agents' ``show_*`` tools
  (``agent_runtimes.tools.cards``) and the gateway's
  (``odoo_accounting_show_invoices``);
- a Reactor UI display: ``_meta["reactor.ui/display"]`` beside the model's
  view (``agent_runtimes.mcp.displays``, ``transports.agui_displays``).

The web chat draws them with the agent's UI plugin. The `agent` prompt draws
them here, under the tool's line: the invoices as a table with their totals,
any other kind as a panel of its fields, its lists of rows as tables. What a
display holds is always drawn: one with nothing to show says so.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional

from reactor.ui import DISPLAY_META_KEY
from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

__all__ = ["ToolDisplay", "display_of", "render_display"]

#: The key that names a card's kind (`agent_runtimes.tools.cards`).
SHOWN_KEY = "shown"


@dataclass
class ToolDisplay:
    """What a tool's answer shows: its kind, its words, its data."""

    #: The card's ``shown`` (``invoices``), or the Reactor display's type.
    kind: str
    data: Dict[str, Any] = field(default_factory=dict)
    #: The Reactor display's text; a card has none.
    text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """The display as the JSON and YAML outputs say it."""
        return {"kind": self.kind, "text": self.text, "data": self.data}


def display_of(result: str) -> Optional[ToolDisplay]:
    """
    The display a tool's answer carries, if it carries one.

    Parameters
    ----------
    result : str
        The tool's result as the AG-UI stream gave it (``TOOL_CALL_RESULT``'s
        content): JSON for an object, else words.

    Returns
    -------
    ToolDisplay or None
        A Reactor display (``_meta["reactor.ui/display"]``), a card (an object
        with ``shown``), or None for any other answer.
    """
    try:
        value = json.loads(result)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    meta = value.get("_meta")
    wire = meta.get(DISPLAY_META_KEY) if isinstance(meta, dict) else None
    if isinstance(wire, dict) and wire.get("type"):
        data = wire.get("data")
        return ToolDisplay(
            kind=str(wire["type"]),
            data=data if isinstance(data, dict) else {},
            text=str(wire.get("text") or ""),
        )
    shown = value.get(SHOWN_KEY)
    if isinstance(shown, str) and shown:
        return ToolDisplay(
            kind=shown, data={k: v for k, v in value.items() if k != SHOWN_KEY}
        )
    return None


def render_display(display: ToolDisplay) -> RenderableType:
    """
    The display drawn for the terminal.

    Parameters
    ----------
    display : ToolDisplay
        What the tool's answer shows.

    Returns
    -------
    RenderableType
        The invoices as a table with their totals; any other kind (or invoices
        that cannot be read as such) as a panel of its fields and tables.
    """
    if display.kind == "invoices":
        drawn = _invoices(display.data)
        if drawn is not None:
            return drawn
    return _panel(display)


# ---- Values ----------------------------------------------------------------


def _literal(value: str, style: Any = "") -> Text:
    """A tool's words drawn as they are: Rich's markup in them is not read."""
    return Text(value, style=style)


def _cell(value: Any) -> str:
    """One value in a cell: a relation by its name, a structure as JSON."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, (list, tuple)):
        # Odoo's relation: [id, name].
        if len(value) == 2 and isinstance(value[0], int) and isinstance(value[1], str):
            return value[1]
        if all(not isinstance(item, (dict, list)) for item in value):
            return ", ".join(_cell(item) for item in value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _label(key: str) -> str:
    """A field's name as a heading: ``due_date`` is ``Due date``."""
    words = key.replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:]


def _amount(value: Optional[float], currency: str) -> str:
    if value is None:
        return ""
    return f"{value:,.2f} {currency}".strip()


def _totals(totals: Any) -> str:
    """``[{currency, total}]`` in words: ``1,200.00 EUR + 30.00 USD``."""
    if not isinstance(totals, list):
        return ""
    return " + ".join(
        _amount(float(item.get("total") or 0.0), str(item.get("currency") or ""))
        for item in totals
        if isinstance(item, dict)
    )


# ---- The invoices ----------------------------------------------------------


def _as_of(value: Any) -> date:
    """The day a card says it was made (its ``as_of``), else today."""
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return date.today()


_KINDS = {
    "out_invoice": "Customer invoice",
    "out_refund": "Customer credit note",
    "in_invoice": "Supplier bill",
    "in_refund": "Supplier credit note",
}

_STATES = {
    "not_paid": "Not paid",
    "partial": "Partly paid",
    "in_payment": "In payment",
    "paid": "Paid",
    "reversed": "Reversed",
}


def _state(invoice: Dict[str, Any]) -> str:
    state = str(invoice.get("state") or "")
    if state == "draft":
        return "Draft"
    if state == "cancel":
        return "Cancelled"
    return _STATES.get(str(invoice.get("payment_state") or ""), "Posted")


def _invoices(data: Dict[str, Any]) -> Optional[RenderableType]:
    """The invoices card as a table, its totals under it; None when it is not one.

    The rows are read as the card reads them (`tools.cards.show_invoices`):
    Odoo's own field names too, a credit note lowering the totals, what is
    still due and how late summed here, never taken from the model.
    """
    from agent_runtimes.chat.tux import STYLE_MUTED, STYLE_SECONDARY, STYLE_WARNING
    from agent_runtimes.tools.cards import invoices_card

    company = str(data.get("company") or "")
    rows = data.get("invoices")
    card = invoices_card(
        rows if isinstance(rows, list) else [],
        company,
        str(data.get("currency") or ""),
        # The day the card was made: how late each is stays what it said.
        as_of=_as_of(data.get("as_of")),
    )
    if not isinstance(card, dict):
        # A refusal in a sentence: the answer is drawn as it is.
        return None
    which = str(data.get("which") or "")
    title = " · ".join(
        part for part in ("Invoices", company, which, card.get("as_of")) if part
    )
    invoices: List[Dict[str, Any]] = card["invoices"]
    if not invoices:
        return Panel(
            Text("No invoices to show.", style=STYLE_MUTED),
            title=_literal(title),
            title_align="left",
            border_style=STYLE_SECONDARY,
        )
    table = Table(
        title=_literal(title, STYLE_SECONDARY),
        title_justify="left",
        title_style=STYLE_SECONDARY,
        header_style="bold",
        border_style=STYLE_MUTED,
    )
    table.add_column("Id", justify="right", style=STYLE_MUTED, no_wrap=True)
    table.add_column("Number", no_wrap=True)
    table.add_column("Partner")
    table.add_column("Kind")
    table.add_column("Date", no_wrap=True)
    table.add_column("Due", no_wrap=True)
    table.add_column("Total", justify="right", no_wrap=True)
    table.add_column("Still due", justify="right", no_wrap=True)
    table.add_column("State")
    table.add_column("Late", justify="right", no_wrap=True)
    # Overdue first, the latest first, as the card puts them.
    ordered = sorted(invoices, key=lambda row: -int(row.get("days_overdue") or 0))
    for row in ordered:
        currency = str(row.get("currency") or "")
        days = int(row.get("days_overdue") or 0)
        due = row.get("amount_due")
        if row.get("state") != "posted" or row.get("payment_state") not in (
            "not_paid",
            "partial",
        ):
            due = None
        elif due is None and row.get("payment_state") == "not_paid":
            # Unpaid, its whole total is due (as the card sums it); a partial
            # payment's balance not given is not known, and left blank.
            due = row.get("total")
        cells = (
            str(row.get("id") or ""),
            str(row.get("number") or "") or "(draft)",
            str(row.get("partner") or ""),
            _KINDS.get(str(row.get("move_type") or ""), ""),
            str(row.get("date") or "")[:10],
            str(row.get("due_date") or "")[:10],
            _amount(row.get("total"), currency),
            _amount(due, currency) if due is not None else "",
            _state(row),
            f"{days} d" if days else "",
        )
        table.add_row(
            *(_literal(cell) for cell in cells),
            style=STYLE_WARNING if days else None,
        )
    lines = [f"{len(invoices)} invoice{'s' if len(invoices) != 1 else ''}"]
    if card.get("due_totals"):
        lines.append(f"still due {_totals(card['due_totals'])}")
    if card.get("overdue"):
        lines.append(
            f"{card['overdue']} overdue ({_totals(card.get('overdue_totals'))})"
        )
    if card.get("drafts"):
        lines.append(
            f"{card['drafts']} draft{'s' if card['drafts'] != 1 else ''} "
            f"to approve ({_totals(card.get('draft_totals'))})"
        )
    footer = Text(" · ".join(lines), style=STYLE_MUTED)
    if data.get("more"):
        footer.append(" · more than the card holds", style=STYLE_WARNING)
    return Group(table, footer)


# ---- Any other display -----------------------------------------------------


def _rows_table(title: str, rows: List[Dict[str, Any]]) -> Table:
    """A list of rows as a table: a column for each field, in their first order."""
    from agent_runtimes.chat.tux import STYLE_MUTED, STYLE_SECONDARY

    columns: List[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    table = Table(
        title=_literal(_label(title), STYLE_SECONDARY),
        title_justify="left",
        title_style=STYLE_SECONDARY,
        header_style="bold",
        border_style=STYLE_MUTED,
    )
    for key in columns:
        numbers = all(
            isinstance(row.get(key), (int, float))
            and not isinstance(row.get(key), bool)
            for row in rows
            if row.get(key) is not None
        )
        # Folded, never cut: what a display holds is all drawn.
        table.add_column(
            _literal(_label(key)),
            justify="right" if numbers else "left",
            overflow="fold",
        )
    for row in rows:
        table.add_row(*(_literal(_cell(row.get(key))) for key in columns))
    return table


def _fields_table(values: Dict[str, Any]) -> Table:
    """Single values as a key and its value on each line."""
    from agent_runtimes.chat.tux import STYLE_MUTED

    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style=STYLE_MUTED, no_wrap=True)
    table.add_column()
    for key, value in values.items():
        table.add_row(_literal(_label(key)), _literal(_cell(value)))
    return table


def _parts(data: Dict[str, Any]) -> List[RenderableType]:
    """A display's data: its single values, then each list and each object."""
    single = {
        key: value
        for key, value in data.items()
        if not isinstance(value, dict)
        and not (
            isinstance(value, list)
            and value
            and all(isinstance(item, dict) for item in value)
        )
    }
    parts: List[RenderableType] = []
    if single:
        parts.append(_fields_table(single))
    for key, value in data.items():
        if key in single:
            continue
        if isinstance(value, list):
            parts.append(_rows_table(key, value))
        elif isinstance(value, dict) and value:
            parts.append(_literal(_label(key), "bold"))
            parts.append(_fields_table(value))
    return parts


def _panel(display: ToolDisplay) -> RenderableType:
    """Any display: its text as Markdown, then its data; never nothing."""
    from agent_runtimes.chat.tux import STYLE_MUTED, STYLE_SECONDARY

    parts: List[RenderableType] = []
    if display.text.strip():
        parts.append(Markdown(display.text))
    parts.extend(_parts(display.data))
    if not parts:
        parts.append(Text("Nothing to show.", style=STYLE_MUTED))
    return Panel(
        Group(*parts),
        title=_literal(_label(display.kind)),
        title_align="left",
        border_style=STYLE_SECONDARY,
    )
