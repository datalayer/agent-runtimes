# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The seed agents' ``show_*`` tools: data checked, totals summed here, refusals said."""

from __future__ import annotations

from datetime import date

from agent_runtimes.specs.backend_tools import get_backend_tool_spec
from agent_runtimes.tools import cards


def test_a_basket_sums_its_total_and_says_when_a_price_is_missing():
    shown = cards.show_basket(
        [
            {
                "title": "Boots",
                "price": 80,
                "quantity": 1,
                "url": "https://shop.example/b",
            },
            {
                "title": "Socks",
                "price": 5.5,
                "quantity": 2,
                "url": "http://insecure.example",
            },
        ],
        "USD",
        shipping=4,
    )
    assert shown["shown"] == "basket"
    assert shown["total"] == 95.0
    assert shown["partial"] is False
    assert shown["items"][1]["url"] == ""
    partial = cards.show_basket([{"title": "Hat"}], "EUR")
    assert partial["partial"] is True and partial["total"] == 0.0


def test_a_compared_product_and_a_basket_item_carry_their_photo_over_https_only():
    photo = "https://images.datalayer.io/landing/demo-shop/tennis-ball.jpg"
    compared = cards.show_comparison(
        [
            {"title": "Tennis Ball", "price": 6.99, "image": photo},
            {"title": "Volleyball", "price": 11.99, "image": "http://x.example/v.jpg"},
        ],
        currency="USD",
    )
    assert [row["image"] for row in compared["products"]] == [photo, ""]
    basket = cards.show_basket(
        [{"title": "Tennis Ball", "price": 6.99, "image": photo}], "USD"
    )
    assert basket["items"][0]["image"] == photo


def test_a_card_refuses_what_it_cannot_show_in_a_sentence():
    assert cards.show_basket([], "USD").startswith("Refused: the basket")
    assert "currency" in cards.show_basket([{"title": "Hat"}], " ")
    assert "three at most" in cards.show_trip_options([{"title": "a"}] * 4)
    refused = cards.show_reconciliation(
        [{"id": "1", "label": "x", "amount": "abc"}], "EUR"
    )
    assert refused.startswith("Refused: the reconciliation") and "row 1" in refused
    assert "own id" in cards.show_reconciliation(
        [
            {"id": "1", "label": "a", "amount": 1},
            {"id": "1", "label": "b", "amount": 2},
        ],
        "EUR",
    )
    assert "pick names no product" in cards.show_comparison([{"title": "A"}], pick="B")
    assert "less than or equal to 100" in cards.show_index_result(
        "ndvi", [{"date": "2026-05-01"}], change={"changed_area_pct": 200}
    )


def test_the_accountants_cards_compute_their_figures():
    lines = cards.show_reconciliation(
        [
            {
                "id": "b1",
                "label": "ACME",
                "amount": 120,
                "invoice": "INV/1",
                "invoice_amount": 100,
            },
            {"id": "b2", "label": "Fee", "amount": -5},
        ],
        "EUR",
    )
    assert lines["matched"] == 1
    assert [line["difference"] for line in lines["lines"]] == [20.0, None]
    balance = cards.show_trial_balance(
        [{"code": "400", "debit": 100}, {"code": "700", "credit": 100}],
        "Oct 2026",
        "EUR",
    )
    assert balance["balanced"] is True and balance["accounts"][0]["balance"] == 100.0
    vat = cards.show_vat_summary(
        [
            {"box": "54", "tax": 210},
            {"box": "59", "tax": 60, "direction": "deductible"},
        ],
        "Q3",
        "EUR",
    )
    assert (vat["due"], vat["deductible"], vat["net"]) == (210.0, 60.0, 150.0)


_INVOICES = [
    {
        "id": 42,
        "number": "INV/2026/0042",
        "partner": "Sample Supplies",
        "date": "2026-12-01",
        "due_date": "2026-12-31",
        "total": 1210,
        "currency": "EUR",
        "state": "draft",
        "payment_state": "not_paid",
        "company": "Sample Company A",
    },
    {
        "id": 43,
        "number": "INV/2026/0043",
        "partner": "Sample Services",
        "total": 99.999,
        "state": "draft",
        "company": "Sample Company A",
    },
    {
        "id": 41,
        "number": "INV/2026/0041",
        "partner": "Sample Supplies",
        "total": 50,
        "currency": "EUR",
        "state": "posted",
        "payment_state": "paid",
    },
]


def test_the_invoices_card_names_its_company_and_sums_the_drafts_here():
    shown = cards.show_invoices(_INVOICES, "Sample Company A", currency="EUR")
    assert shown["shown"] == "invoices"
    assert shown["company"] == "Sample Company A"
    assert [invoice["id"] for invoice in shown["invoices"]] == ["42", "43", "41"]
    # An invoice that does not name its company or currency takes the session's.
    assert {invoice["company"] for invoice in shown["invoices"]} == {"Sample Company A"}
    assert shown["invoices"][1]["currency"] == "EUR"
    assert shown["drafts"] == 2
    assert shown["draft_totals"] == [{"currency": "EUR", "total": 1310.0}]


def test_the_invoices_card_says_what_is_still_due_and_how_late_it_is(monkeypatch):
    monkeypatch.setattr(cards, "_today", lambda: date(2026, 12, 20))
    bill = {"state": "posted", "move_type": "in_invoice", "currency": "EUR"}
    shown = cards.show_invoices(
        [
            # Late by 10 days, partly paid: what is left on it, not its total.
            {
                **bill,
                "id": 1,
                "total": 300,
                "amount_due": 100.5,
                "payment_state": "partial",
                "due_date": "2026-12-10",
            },
            # Due today: not late yet.
            {
                **bill,
                "id": 2,
                "total": 50,
                "payment_state": "not_paid",
                "due_date": "2026-12-20",
            },
            # A credit note lowers what is due, and is never late.
            {
                **bill,
                "id": 3,
                "total": 20,
                "move_type": "in_refund",
                "payment_state": "not_paid",
                "due_date": "2026-11-01",
            },
            # Paid, and a draft past its date: nothing due on either.
            {
                **bill,
                "id": 4,
                "total": 9,
                "payment_state": "paid",
                "due_date": "2026-01-01",
            },
            # Odoo says an unset field as false.
            {
                **bill,
                "id": 5,
                "total": 7,
                "state": "draft",
                "due_date": "2026-01-01",
                "number": False,
                "payment_state": "not_paid",
            },
            # Partly paid, what is left not given: late, and in no total.
            {
                **bill,
                "id": 6,
                "total": 1000,
                "payment_state": "partial",
                "due_date": "2026-12-19",
            },
        ],
        "Sample Company A",
    )
    assert shown["as_of"] == "2026-12-20"
    assert [row["days_overdue"] for row in shown["invoices"]] == [10, 0, 0, 0, 0, 1]
    assert shown["overdue"] == 2
    assert shown["due_totals"] == [{"currency": "EUR", "total": 130.5}]
    assert shown["overdue_totals"] == [{"currency": "EUR", "total": 100.5}]
    assert shown["draft_totals"] == [{"currency": "EUR", "total": 7.0}]
    assert shown["invoices"][4]["number"] == ""


def test_the_invoices_card_reads_the_rows_as_odoo_gave_them(monkeypatch):
    monkeypatch.setattr(cards, "_today", lambda: date(2026, 12, 20))
    draft = {
        "id": 41,
        "name": "/",
        "move_type": "in_invoice",
        "partner_id": [7, "Sample Supplies"],
        "invoice_date": False,
        "invoice_date_due": "2026-12-31",
        "currency_id": [1, "EUR"],
        "amount_untaxed": 100.0,
        "amount_tax": 21.0,
        "amount_total": 121.0,
        "amount_residual": 121.0,
        "state": "draft",
        "payment_state": "not_paid",
    }
    posted = {
        **draft,
        "id": 42,
        "name": "BILL/2026/12/0042",
        "partner_id": False,
        "invoice_date_due": "2026-12-18",
        "amount_residual": 21.0,
        "state": "posted",
        "payment_state": "partial",
    }
    shown = cards.show_invoices([draft, posted], "Sample Company A")
    first, second = shown["invoices"]
    assert (first["id"], first["number"], first["partner"]) == (
        "41",
        "",
        "Sample Supplies",
    )
    assert (first["date"], first["due_date"]) == ("", "2026-12-31")
    assert (first["currency"], first["total"]) == ("EUR", 121.0)
    assert (second["number"], second["partner"]) == ("BILL/2026/12/0042", "")
    assert (second["amount_due"], second["days_overdue"]) == (21.0, 2)
    assert shown["due_totals"] == [{"currency": "EUR", "total": 21.0}]
    # A row naming another company is still refused.
    other = cards.show_invoices(
        [{**draft, "company_id": [2, "Sample Company B"]}], "Sample Company A"
    )
    assert other.startswith("Refused")


def test_the_invoices_card_shows_an_empty_company():
    shown = cards.show_invoices([], "Sample Company B")
    assert shown["invoices"] == [] and shown["drafts"] == 0
    assert shown["draft_totals"] == []


def test_the_invoices_card_refuses_another_company_and_what_it_cannot_show():
    other = [*_INVOICES, {**_INVOICES[0], "id": 50, "company": "Sample Company B"}]
    refused = cards.show_invoices(other, "Sample Company A")
    assert refused.startswith("Refused: the invoices")
    assert "Sample Company B" in refused and "Sample Company A only" in refused
    assert "session's company" in cards.show_invoices(_INVOICES, " ")
    assert "own id" in cards.show_invoices(
        [_INVOICES[0], _INVOICES[0]], "Sample Company A"
    )
    assert "state" in cards.show_invoices(
        [{**_INVOICES[0], "state": "approved"}], "Sample Company A"
    )
    assert "total" in cards.show_invoices(
        [{"id": 1, "state": "draft"}], "Sample Company A"
    )
    assert "at most" in cards.show_invoices(
        [{**_INVOICES[0], "id": n} for n in range(51)], "Sample Company A"
    )
    assert "is a list" in cards.show_invoices("INV/1", "Sample Company A")


def test_the_traveller_and_terra_cards_order_and_complete_their_data():
    options = cards.show_trip_options(
        [{"title": "Lisbon"}, {"title": "Porto", "currency": "USD"}], "EUR"
    )
    assert [(o["id"], o["currency"]) for o in options["options"]] == [
        ("option-1", "EUR"),
        ("option-2", "USD"),
    ]
    assert "no day has a stop" in cards.show_itinerary([{"date": "2026-11-20"}])
    budget = cards.show_trip_budget(
        [{"label": "Flight", "amount": 300}, {"label": "Hotel", "amount": 250}],
        "EUR",
        500,
    )
    assert (budget["total"], budget["left"]) == (550.0, -50.0)
    scenes = cards.show_scenes(
        [{"date": "2026-08-01"}, {"date": "2026-05-01", "cloud_cover": 3}]
    )
    assert [scene["date"] for scene in scenes["scenes"]] == ["2026-05-01", "2026-08-01"]
    index = cards.show_index_result(
        "ndvi", [{"date": "2026-08-01", "mean": 0.4}], image="javascript:x"
    )
    assert index["index"] == "NDVI" and index["image"] == ""


def test_the_trip_map_keeps_the_points_a_tool_returned_and_its_attribution():
    # The Traveller's options on a real map (Overture Maps).
    shown = cards.show_trip_map(
        [
            {
                "title": "Best balance",
                "places": [
                    {
                        "name": "Casa Portuguesa do Pastel de Bacalhau",
                        "lat": 38.710182,
                        "lon": -9.137451,
                        "kind": "food",
                        "day": 2,
                        "url": "https://www.openstreetmap.org/?mlat=38.71",
                    },
                    {
                        "name": "Hotel Rio Baixa",
                        "lat": 38.7112,
                        "lon": -9.1385,
                        "kind": "stay",
                    },
                    {
                        "name": "Tower",
                        "lat": 38.6916,
                        "lon": -9.2160,
                        "kind": "museum",
                        "url": "javascript:x",
                    },
                ],
            },
            {
                "id": "cheapest",
                "title": "Cheapest",
                "places": [{"name": "Alfama", "lat": 38.7118, "lon": -9.1300}],
            },
        ],
        title="Lisbon · 12–15 Mar",
        attribution="Places: Overture Maps Foundation (overturemaps.org), release 2026-11-18.0; from meta (CDLA-Permissive-2.0).",
    )
    assert shown["shown"] == "trip-map" and shown["title"] == "Lisbon · 12–15 Mar"
    assert [o["id"] for o in shown["options"]] == ["option-1", "cheapest"]
    food, stay, tower = shown["options"][0]["places"]
    assert (food["kind"], food["day"], stay["kind"], stay["day"]) == (
        "food",
        2,
        "stay",
        None,
    )
    # A kind it does not know is a sight; a link that is not https is dropped.
    assert tower["kind"] == "sight" and tower["url"] == ""
    assert "Overture Maps Foundation" in shown["attribution"]
    # The box the map opens on holds every point of every option.
    west, south, east, north = shown["bounds"]
    assert west <= -9.2160 and east >= -9.1300 and south <= 38.6916 and north >= 38.7118


def test_the_trip_map_refuses_what_it_cannot_draw():
    assert "three at most" in cards.show_trip_map(
        [{"title": "a", "places": [{"name": "x", "lat": 1, "lon": 1}]}] * 4
    )
    assert "lat" in cards.show_trip_map(
        [{"title": "a", "places": [{"name": "x", "lat": 120, "lon": 1}]}]
    )
    assert "no option has a place" in cards.show_trip_map(
        [{"title": "a", "places": []}]
    )
    assert cards.show_trip_map([]).startswith("Refused")


def test_each_show_tool_is_a_catalogue_backend_tool_bringing_its_card():
    for tool_id, method, plugin in (
        ("show-comparison", "show_comparison", "product-comparison"),
        ("show-basket", "show_basket", "shopping-basket"),
        ("show-reconciliation", "show_reconciliation", "bank-reconciliation"),
        ("show-invoices", "show_invoices", "invoice-approval"),
        ("show-trial-balance", "show_trial_balance", "trial-balance"),
        ("show-vat-summary", "show_vat_summary", "vat-summary"),
        ("show-trip-options", "show_trip_options", "trip-options"),
        ("show-itinerary", "show_itinerary", "trip-itinerary"),
        ("show-trip-budget", "show_trip_budget", "trip-budget"),
        ("show-trip-map", "show_trip_map", "trip-map"),
        ("show-scenes", "show_scenes", "earth-scenes"),
        ("show-index-result", "show_index_result", "earth-index"),
    ):
        spec = get_backend_tool_spec(tool_id)
        assert spec is not None, tool_id
        assert spec.runtime.method == method and spec.approval == "auto"
        assert callable(getattr(cards, method))
        assert spec.ui[0].plugin == plugin
