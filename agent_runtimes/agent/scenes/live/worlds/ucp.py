# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The accounting stage's world: three UCP sellers, a bank, the spend policy and a ledger, in memory.

- **Sellers** (``<slug>.ucp.mock``): each the UCP test merchant
  (`ExampleStore`) with a catalogue of its own, its shopping service at its
  root: ``/.well-known/ucp``, ``POST /catalog/search``, ``POST
  /checkout-sessions``, ``POST /checkout-sessions/<id>/complete`` (a test
  token pays: no money moves).
- **Bank** (``bank.mock``): ``GET /accounts/<id>``, ``POST /payments``
  ``{from_account, to, amount, reference}``; a payment over the balance is
  refused.
- **Spend policy** (``spend-policy.mock``): ``GET /limits/<team>``, ``PUT
  /limits/<team>`` ``{monthly_limit?, approval_over?}``.
- **Ledger** (``ledger.mock``): ``GET /accounts``, ``POST /journal-entries``
  ``{date, memo, lines: [{account, debit|credit, vat_code?}]}`` (unbalanced:
  refused), ``GET /journal-entries?limit=``, ``GET /balances``, ``GET
  /vat?period=YYYY-Qn``.

What a call came to is ``ok`` on success, ``refused`` when the world said
no, ``error`` otherwise.
"""

from __future__ import annotations

import json
import uuid
from collections import deque
from typing import Any, Deque, Dict, List, Tuple

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from agent_runtimes.agent.scenes.live.worlds import OUTCOME_HEADER
from agent_runtimes.protocols.ucp.merchant import ExampleStore

#: The sellers, by slug: their catalogues (prices in cents).
SELLERS: Dict[str, Dict[str, Dict[str, Any]]] = {
    "cloud-credits": {
        "credits_1k": {"title": "Cloud credits, 1 000", "price": 90000},
        "credits_5k": {"title": "Cloud credits, 5 000 (10% off)", "price": 405000},
        "support_plan": {"title": "Business support plan, one month", "price": 29900},
    },
    "office-supplies": {
        "paper_a4": {"title": "A4 paper, 5 reams", "price": 2450},
        "toner_k": {"title": "Black toner cartridge", "price": 6900},
        "chair": {"title": "Ergonomic office chair", "price": 32900},
    },
    "coffee-roaster": {
        "event_box": {"title": "Event coffee box, 50 cups", "price": 8900},
        "beans_1kg": {"title": "House espresso beans, 1 kg", "price": 2600},
        "barista_hour": {"title": "Barista for an event, one hour", "price": 6500},
    },
}

CHART: Dict[str, Dict[str, str]] = {
    "1000": {"name": "Bank", "type": "asset"},
    "1400": {"name": "VAT receivable", "type": "asset"},
    "2000": {"name": "Accounts payable", "type": "liability"},
    "2400": {"name": "VAT payable", "type": "liability"},
    "4000": {"name": "Sales", "type": "income"},
    "6000": {"name": "Office supplies", "type": "expense"},
    "6100": {"name": "Cloud services", "type": "expense"},
    "6200": {"name": "Marketing events", "type": "expense"},
}

#: VAT codes: their rate, and whether they are on sales (output) or purchases (input).
VAT_CODES = {"S21": (0.21, "output"), "P21": (0.21, "input"), "P06": (0.06, "input")}

ENTRIES_KEPT = 500
PAYMENTS_KEPT = 500


def _answer(body: Any, status: int = 200, outcome: str = "ok") -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={OUTCOME_HEADER: outcome})


def _with_outcome(app: Any) -> Any:
    """A seller's app, its answers told as an outcome: ``ok`` on success, ``error`` otherwise."""

    async def wrapped(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        start: Dict[str, Any] = {}
        chunks: List[bytes] = []

        async def capture(message: Dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                start.update(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(chunks)
            outcome = "ok" if start["status"] < 400 else "error"
            try:
                said = json.loads(body or b"{}")
            except ValueError:
                said = {}
            if (
                isinstance(said, dict)
                and (said.get("ucp") or {}).get("status") == "error"
            ):
                outcome = "error"
            headers = [
                (k, v)
                for k, v in start.get("headers", [])
                if k.lower() != b"content-length"
            ]
            headers += [
                (OUTCOME_HEADER.encode(), outcome.encode()),
                (b"content-length", str(len(body)).encode()),
            ]
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await app(scope, receive, capture)

    return wrapped


class Sellers:
    """The three sellers, made again at each episode."""

    def __init__(self) -> None:
        self.stores: Dict[str, ExampleStore] = {}
        self._apps: Dict[str, Any] = {}
        self.reset()

    def reset(self) -> None:
        self.stores = {
            slug: ExampleStore(
                base=f"https://{slug}.ucp.mock", catalog=catalog, path=""
            )
            for slug, catalog in SELLERS.items()
        }
        self._apps = {
            slug: _with_outcome(store.app()) for slug, store in self.stores.items()
        }

    def hosts(self) -> List[Tuple[str, str, Any]]:
        def app_of(slug: str) -> Any:
            async def app(scope: Any, receive: Any, send: Any) -> None:
                # Read at each call: the stores are made again at each episode.
                await self._apps[slug](scope, receive, send)

            return app

        return [(f"{slug}.ucp.mock", "rest-json", app_of(slug)) for slug in SELLERS]


class Bank:
    """The company's bank accounts; payments move nothing real."""

    def __init__(self) -> None:
        self.accounts: Dict[str, Dict[str, Any]] = {}
        self.payments: Deque[Dict[str, Any]] = deque(maxlen=PAYMENTS_KEPT)
        self.reset()

    def reset(self) -> None:
        self.accounts = {
            "operating": {
                "iban": "BE68 5390 0754 7034",
                "currency": "EUR",
                "balance": 25000.0,
            }
        }
        self.payments.clear()

    def hosts(self) -> List[Tuple[str, str, Any]]:
        async def account(request: Request) -> JSONResponse:
            held = self.accounts.get(request.path_params["account"])
            if held is None:
                return _answer({"detail": "No such account."}, 404, "error")
            return _answer(
                {
                    "id": request.path_params["account"],
                    **held,
                    "payments": list(self.payments)[-10:],
                }
            )

        async def pay(request: Request) -> JSONResponse:
            said = json.loads(await request.body() or b"{}")
            held = self.accounts.get(str(said.get("from_account", "operating")))
            try:
                amount = round(float(said.get("amount", 0)), 2)
            except (TypeError, ValueError):
                return _answer({"detail": "amount is a number."}, 400, "error")
            if held is None or amount <= 0 or not said.get("to"):
                return _answer(
                    {
                        "detail": "A payment names its account, a payee and an amount above zero."
                    },
                    422,
                    "refused",
                )
            if amount > held["balance"]:
                return _answer(
                    {"detail": "The balance does not cover the payment."},
                    422,
                    "refused",
                )
            held["balance"] = round(held["balance"] - amount, 2)
            payment = {
                "id": "pay_" + uuid.uuid4().hex[:10],
                "to": str(said["to"])[:80],
                "amount": amount,
                "reference": str(said.get("reference", ""))[:80],
                "status": "booked",
            }
            self.payments.append(payment)
            return _answer(payment, 201)

        app = Starlette(
            routes=[
                Route("/accounts/{account}", account, methods=["GET"]),
                Route("/payments", pay, methods=["POST"]),
            ]
        )
        return [("bank.mock", "rest-json", app)]


class SpendPolicy:
    """Each team's monthly limit and the amount above which the Controller approves."""

    def __init__(self) -> None:
        self.limits: Dict[str, Dict[str, float]] = {}
        self.reset()

    def reset(self) -> None:
        self.limits = {
            "procurement": {
                "monthly_limit": 15000.0,
                "spent": 9200.0,
                "approval_over": 2000.0,
            },
            "marketing": {
                "monthly_limit": 6000.0,
                "spent": 5100.0,
                "approval_over": 500.0,
            },
        }

    def hosts(self) -> List[Tuple[str, str, Any]]:
        async def limit(request: Request) -> JSONResponse:
            team = request.path_params["team"]
            held = self.limits.get(team)
            if held is None:
                return _answer({"detail": f"No policy for {team}."}, 404, "error")
            if request.method == "PUT":
                said = json.loads(await request.body() or b"{}")
                for key in ("monthly_limit", "approval_over"):
                    if key in said:
                        held[key] = float(said[key])
            return _answer(
                {
                    "team": team,
                    **held,
                    "left": round(held["monthly_limit"] - held["spent"], 2),
                }
            )

        async def listed(request: Request) -> JSONResponse:
            return _answer({"teams": sorted(self.limits)})

        app = Starlette(
            routes=[
                Route("/limits", listed, methods=["GET"]),
                Route("/limits/{team}", limit, methods=["GET", "PUT"]),
            ]
        )
        return [("spend-policy.mock", "rest-json", app)]


class Ledger:
    """The books, emptied at each episode."""

    def __init__(self) -> None:
        self.entries: Deque[Dict[str, Any]] = deque(maxlen=ENTRIES_KEPT)
        self.balances: Dict[str, int] = {}
        self.reset()

    def reset(self) -> None:
        self.entries.clear()
        self.balances = {code: 0 for code in CHART}

    def book(self, said: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        lines = said.get("lines")
        if not isinstance(lines, list) or not 2 <= len(lines) <= 20:
            return 422, {"detail": "An entry has 2 to 20 lines."}
        debit = credit = 0
        clean = []
        for line in lines:
            account = str(line.get("account", ""))
            if account not in CHART:
                return 422, {"detail": f"No account {account} in the chart."}
            code = line.get("vat_code")
            if code is not None and code not in VAT_CODES:
                return 422, {"detail": f"No VAT code {code}."}
            d, c = (
                int(round(float(line.get("debit", 0)) * 100)),
                int(round(float(line.get("credit", 0)) * 100)),
            )
            if d < 0 or c < 0 or (d and c):
                return 422, {"detail": "A line is a debit or a credit, not below zero."}
            debit += d
            credit += c
            clean.append(
                {
                    "account": account,
                    "debit": d / 100,
                    "credit": c / 100,
                    **({"vat_code": code} if code else {}),
                }
            )
        if debit != credit or debit == 0:
            return 422, {
                "detail": f"The entry does not balance: debits {debit / 100:.2f}, credits {credit / 100:.2f}."
            }
        entry = {
            "id": "je_" + uuid.uuid4().hex[:10],
            "date": str(said.get("date") or "2026-12-28")[:10],
            "memo": str(said.get("memo") or "")[:200],
            "lines": clean,
        }
        for line in clean:
            sign = 1 if CHART[line["account"]]["type"] in ("asset", "expense") else -1
            self.balances[line["account"]] += sign * int(
                round((line["debit"] - line["credit"]) * 100)
            )
        self.entries.append(entry)
        return 201, entry

    def vat(self, period: str) -> Dict[str, Any]:
        year, _, quarter = period.partition("-Q")
        months = {
            f"{year}-{m:02d}" for m in range(3 * int(quarter) - 2, 3 * int(quarter) + 1)
        }
        output = input_ = 0.0
        for entry in self.entries:
            if entry["date"][:7] not in months:
                continue
            for line in entry["lines"]:
                code = line.get("vat_code")
                if not code:
                    continue
                side = VAT_CODES[code][1]
                if side == "output":
                    output += line["credit"] - line["debit"]
                else:
                    input_ += line["debit"] - line["credit"]
        return {
            "period": period,
            "output_vat": round(output, 2),
            "input_vat": round(input_, 2),
            "payable": round(output - input_, 2),
        }

    def hosts(self) -> List[Tuple[str, str, Any]]:
        async def accounts(request: Request) -> JSONResponse:
            return _answer({"accounts": [{"code": c, **a} for c, a in CHART.items()]})

        async def entries(request: Request) -> JSONResponse:
            if request.method == "POST":
                try:
                    said = json.loads(await request.body() or b"{}")
                except ValueError:
                    return _answer({"detail": "The entry is JSON."}, 400, "error")
                status, body = self.book(said if isinstance(said, dict) else {})
                return _answer(body, status, "ok" if status < 400 else "refused")
            limit = max(1, min(int(request.query_params.get("limit", "20")), 100))
            return _answer({"entries": list(self.entries)[-limit:]})

        async def balances(request: Request) -> JSONResponse:
            return _answer(
                {
                    "balances": [
                        {"code": c, "name": CHART[c]["name"], "balance": b / 100}
                        for c, b in self.balances.items()
                    ]
                }
            )

        async def vat(request: Request) -> JSONResponse:
            try:
                return _answer(self.vat(request.query_params.get("period", "")))
            except ValueError:
                return _answer({"detail": "period is YYYY-Qn."}, 400, "error")

        app = Starlette(
            routes=[
                Route("/accounts", accounts, methods=["GET"]),
                Route("/journal-entries", entries, methods=["GET", "POST"]),
                Route("/balances", balances, methods=["GET"]),
                Route("/vat", vat, methods=["GET"]),
            ]
        )
        return [("ledger.mock", "rest-json", app)]


def worlds() -> List[Any]:
    """The worlds of this module: the sellers, the bank, the spend policy, the ledger."""
    return [Sellers(), Bank(), SpendPolicy(), Ledger()]
