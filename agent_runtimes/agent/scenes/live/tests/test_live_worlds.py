# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The accounting and analysis worlds and the router: bounded, in memory, nothing real reached."""

from __future__ import annotations

import httpx
import pytest

from agent_runtimes.agent.scenes.live.worlds import (
    OUTCOME_HEADER,
    LoopbackTransport,
    WorldRouter,
    data,
    ucp,
)

UCP_HEADERS = {
    "ucp-agent": 'profile="https://stage.mock/.well-known/ucp"',
    "request-id": "r1",
}


def _client(worlds, host: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=WorldRouter(worlds, actors=None)),
        base_url=f"http://{host}",
    )


def test_each_module_says_its_worlds() -> None:
    assert [type(w).__name__ for w in ucp.worlds()] == [
        "Sellers",
        "Bank",
        "SpendPolicy",
        "Ledger",
    ]
    assert [type(w).__name__ for w in data.worlds()] == ["ProductData"]


@pytest.mark.asyncio
async def test_a_seller_answers_ucp_at_its_root_with_its_own_catalogue_and_is_made_again_each_episode() -> (
    None
):
    sellers = ucp.Sellers()
    async with _client([sellers], "cloud-credits.ucp.mock") as client:
        profile = (await client.get("/.well-known/ucp")).json()
        found = await client.post(
            "/catalog/search", json={"query": "credits"}, headers=UCP_HEADERS
        )
        unknown = await client.get("/x", headers={"host": "nowhere.mock"})
    assert (
        profile["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"]
        == "https://cloud-credits.ucp.mock"
    )
    assert found.headers[OUTCOME_HEADER] == "ok"
    assert [p["id"] for p in found.json()["products"]] == ["credits_1k", "credits_5k"]
    assert unknown.status_code == 421
    before = sellers.stores["cloud-credits"]
    sellers.reset()
    assert sellers.stores["cloud-credits"] is not before


@pytest.mark.asyncio
async def test_the_bank_pays_within_its_balance_and_the_spend_policy_answers_per_team() -> (
    None
):
    worlds = [ucp.Bank(), ucp.SpendPolicy()]
    async with _client(worlds, "bank.mock") as client:
        paid = await client.post(
            "/payments",
            json={
                "from_account": "operating",
                "to": "Coffee Roaster",
                "amount": 89,
                "reference": "cs-3",
            },
        )
        too_much = await client.post(
            "/payments",
            json={"from_account": "operating", "to": "Cloud Credits", "amount": 1e6},
        )
        account = (await client.get("/accounts/operating")).json()
        limit = await client.get(
            "/limits/marketing", headers={"host": "spend-policy.mock"}
        )
    assert paid.status_code == 201 and paid.headers[OUTCOME_HEADER] == "ok"
    assert too_much.status_code == 422 and too_much.headers[OUTCOME_HEADER] == "refused"
    assert (
        account["balance"] == 24911.0
        and account["payments"][0]["to"] == "Coffee Roaster"
    )
    assert limit.json() == {
        "team": "marketing",
        "monthly_limit": 6000.0,
        "spent": 5100.0,
        "approval_over": 500.0,
        "left": 900.0,
    }


@pytest.mark.asyncio
async def test_the_ledger_books_a_balanced_journal_entry_refuses_an_unbalanced_one_and_returns_vat() -> (
    None
):
    ledger = ucp.Ledger()
    async with _client([ledger], "ledger.mock") as client:
        booked = await client.post(
            "/journal-entries",
            json={
                "date": "2026-11-14",
                "memo": "Event coffee",
                "lines": [
                    {"account": "6200", "debit": 89.0},
                    {"account": "1400", "debit": 18.69, "vat_code": "P21"},
                    {"account": "2000", "credit": 107.69},
                ],
            },
        )
        refused = await client.post(
            "/journal-entries",
            json={
                "lines": [
                    {"account": "6000", "debit": 1},
                    {"account": "2000", "credit": 2},
                ]
            },
        )
        vat = (await client.get("/vat", params={"period": "2026-Q4"})).json()
        balances = {
            b["code"]: b["balance"]
            for b in (await client.get("/balances")).json()["balances"]
        }
    assert booked.status_code == 201 and booked.headers[OUTCOME_HEADER] == "ok"
    assert (
        refused.status_code == 422
        and refused.headers[OUTCOME_HEADER] == "refused"
        and "does not balance" in refused.json()["detail"]
    )
    assert vat == {
        "period": "2026-Q4",
        "output_vat": 0.0,
        "input_vat": 18.69,
        "payable": -18.69,
    }
    assert balances["6200"] == 89.0 and balances["2000"] == 107.69
    ledger.reset()
    assert not ledger.entries


@pytest.mark.asyncio
async def test_the_product_data_is_bounded_seeded_per_episode_and_queried() -> None:
    product = data.ProductData()
    async with _client([product], "warehouse.mock") as client:
        series = (
            await client.get(
                "/activation", params={"weeks": 999}, headers={"host": "metrics.mock"}
            )
        ).json()["series"]
        recorded = await client.post(
            "/responses", json={"count": 12}, headers={"host": "survey.mock"}
        )
        summary = (
            await client.get("/responses", headers={"host": "survey.mock"})
        ).json()
        assert (await client.get("/tables/onboarding_events")).status_code == 404
        loaded = await client.post("/tables/onboarding_events", json={"rows": 10_000})
        split = (
            await client.get("/tables/onboarding_events", params={"split": "variant"})
        ).json()
        rates = (
            await client.post(
                "/queries",
                json={
                    "table": "onboarding_events",
                    "group_by": "variant",
                    "measure": "rate:activated",
                },
            )
        ).json()
        first = (await client.get("/tables/onboarding_events")).json()["rows"]
        product.reset()
        await client.post("/tables/onboarding_events", json={"rows": 100})
        other = (await client.get("/tables/onboarding_events")).json()["rows"]
    assert len(series) == data.MAX_WEEKS
    assert (
        recorded.status_code == 201
        and summary["total"] == 12
        and sum(summary["stuck_at"].values()) == 12
    )
    assert loaded.json()["loaded"] == data.MAX_TABLE_ROWS
    assert sum(split["counts"].values()) == data.MAX_TABLE_ROWS
    assert [row["variant"] for row in rates["rows"]] == [
        "new_onboarding",
        "old_onboarding",
    ]
    assert all(0 <= row["rate:activated"] <= 1 for row in rates["rows"])
    assert first != other


@pytest.mark.asyncio
async def test_the_loopback_transport_refuses_any_host_but_a_mock_one() -> None:
    async with httpx.AsyncClient(transport=LoopbackTransport(9)) as client:
        with pytest.raises(httpx.ConnectError, match="no mock world"):
            await client.get("https://s3.amazonaws.com/")


def test_a_world_host_outside_mock_is_refused() -> None:
    class Bad:
        def hosts(self):
            return [("api.example.com", "rest-json", None)]

        def reset(self):
            pass

    with pytest.raises(ValueError, match="is in .mock"):
        WorldRouter([Bad()], actors=None)
