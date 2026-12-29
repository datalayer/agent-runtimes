# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The analysis stage's world: product metrics, a field survey and a data warehouse, generated, in memory.

- **Metrics** (``metrics.mock``): ``GET /activation?weeks=N`` (weekly
  sign-ups and activation rate, N ≤ 26), ``GET /retention?weeks=N``.
- **Survey** (``survey.mock``): ``GET /questions``, ``POST /responses``
  (``{count?}``: the field researcher's interviews, generated, ≤ 50 a call),
  ``GET /responses`` (their summary and the last 20).
- **Warehouse** (``warehouse.mock``): ``GET /tables``, ``POST
  /tables/<name>`` (``{rows?}``: loaded from the product's events, ≤ 2 000),
  ``GET /tables/<name>?split=<column>`` (counts by a column),
  ``POST /queries`` ``{table, group_by, measure: count|avg:<col>|rate:<col>}``.

The rows are drawn from a generator seeded by the episode: the same in an
episode, others at the next. Everything is bounded.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from typing import Any, Dict, List, Tuple

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from agent_runtimes.agent.scenes.live.worlds import OUTCOME_HEADER

MAX_WEEKS = 26
MAX_TABLE_ROWS = 2000
MAX_RESPONSES = 300

STEPS = (
    "signed_up",
    "verified_email",
    "created_project",
    "invited_teammate",
    "activated",
)
VARIANTS = ("old_onboarding", "new_onboarding")
QUESTIONS = (
    "What did you want to do first?",
    "Where did you get stuck?",
    "What made you invite a teammate, or not?",
)
STUCK_AT = (
    "verifying the email",
    "creating the first project",
    "inviting a teammate",
    "nowhere",
)


def _answer(body: Any, status: int = 200, outcome: str = "ok") -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={OUTCOME_HEADER: outcome})


def _bounded(said: str, default: int, top: int) -> int:
    return max(1, min(int(said or default), top))


class ProductData:
    """The product's metrics, interviews and warehouse, seeded per episode."""

    def __init__(self) -> None:
        self.episode = 0
        self.tables: Dict[str, Dict[str, Any]] = {}
        self.responses: List[Dict[str, Any]] = []
        self.reset()

    def reset(self) -> None:
        self.episode += 1
        self.tables = {}
        self.responses = []

    def _rng(self, what: str) -> random.Random:
        return random.Random(f"{what}:{self.episode}")  # nosec B311 - seeded mock data

    # --- generators --------------------------------------------------------------

    def _events(self, count: int) -> Tuple[List[str], List[List[Any]]]:
        rng = self._rng("events")
        rows = []
        for index in range(count):
            variant = rng.choice(VARIANTS)
            # The new onboarding loses fewer people at the project step.
            keep = (0.92, 0.7 if variant == "old_onboarding" else 0.82, 0.55, 0.8)
            reached = 0
            while reached < len(STEPS) - 1 and rng.random() < keep[reached]:
                reached += 1
            rows.append(
                [
                    f"u{index + 1:05d}",
                    f"2026-W{rng.randint(41, 52)}",
                    variant,
                    STEPS[reached],
                ]
            )
        return ["user", "week", "variant", "step"], rows

    def activation(self, weeks: int) -> List[Dict[str, Any]]:
        rng = self._rng("activation")
        series = []
        for week in range(52 - weeks + 1, 53):
            signups = rng.randint(380, 520)
            rate = round(
                0.31 + (0.05 if week > 48 else 0) + rng.uniform(-0.03, 0.03), 3
            )
            series.append(
                {
                    "week": f"2026-W{week}",
                    "signups": signups,
                    "activated": int(signups * rate),
                    "activation_rate": rate,
                }
            )
        return series

    # --- the apps ----------------------------------------------------------------

    def _metrics(self) -> Starlette:
        async def activation(request: Request) -> JSONResponse:
            try:
                weeks = _bounded(request.query_params.get("weeks", ""), 8, MAX_WEEKS)
            except ValueError:
                return _answer({"detail": "weeks is a number."}, 400, "error")
            return _answer({"metric": "activation", "series": self.activation(weeks)})

        async def retention(request: Request) -> JSONResponse:
            try:
                weeks = _bounded(request.query_params.get("weeks", ""), 8, MAX_WEEKS)
            except ValueError:
                return _answer({"detail": "weeks is a number."}, 400, "error")
            rng = self._rng("retention")
            return _answer(
                {
                    "metric": "retention",
                    "series": [
                        {
                            "week": w + 1,
                            "retained": round(
                                0.9 ** (w + 1) + rng.uniform(-0.02, 0.02), 3
                            ),
                        }
                        for w in range(weeks)
                    ],
                }
            )

        return Starlette(
            routes=[Route("/activation", activation), Route("/retention", retention)]
        )

    def _survey(self) -> Starlette:
        async def questions(request: Request) -> JSONResponse:
            return _answer({"questions": list(QUESTIONS)})

        async def responses(request: Request) -> JSONResponse:
            if request.method == "POST":
                said = json.loads(await request.body() or b"{}")
                count = max(
                    1,
                    min(
                        int(said.get("count", 12) if isinstance(said, dict) else 12), 50
                    ),
                )
                if len(self.responses) + count > MAX_RESPONSES:
                    return _answer(
                        {
                            "detail": f"The survey holds {MAX_RESPONSES} responses an episode."
                        },
                        422,
                        "refused",
                    )
                rng = self._rng(f"survey:{len(self.responses)}")
                for _ in range(count):
                    self.responses.append(
                        {
                            "respondent": f"r{len(self.responses) + 1:03d}",
                            "stuck_at": rng.choice(STUCK_AT),
                            "would_recommend": rng.randint(0, 10),
                        }
                    )
                return _answer({"recorded": count, "total": len(self.responses)}, 201)
            stuck = Counter(r["stuck_at"] for r in self.responses)
            return _answer(
                {
                    "total": len(self.responses),
                    "stuck_at": dict(stuck),
                    "last": self.responses[-20:],
                }
            )

        return Starlette(
            routes=[
                Route("/questions", questions),
                Route("/responses", responses, methods=["GET", "POST"]),
            ]
        )

    def _warehouse(self) -> Starlette:
        async def tables(request: Request) -> JSONResponse:
            return _answer(
                {
                    "tables": [
                        {"name": n, "columns": t["columns"], "rows": len(t["rows"])}
                        for n, t in self.tables.items()
                    ]
                }
            )

        async def table(request: Request) -> JSONResponse:
            name = request.path_params["table"]
            if request.method == "POST":
                said = json.loads(await request.body() or b"{}")
                count = max(
                    1,
                    min(
                        int(said.get("rows", 1000) if isinstance(said, dict) else 1000),
                        MAX_TABLE_ROWS,
                    ),
                )
                columns, rows = self._events(count)
                self.tables[name] = {"columns": columns, "rows": rows}
                return _answer(
                    {"table": name, "loaded": len(rows), "columns": columns}, 201
                )
            held = self.tables.get(name)
            if held is None:
                return _answer(
                    {"detail": f"No table {name}: load it first."}, 404, "error"
                )
            split = request.query_params.get("split")
            if split:
                if split not in held["columns"]:
                    return _answer({"detail": f"No column {split}."}, 400, "error")
                at = held["columns"].index(split)
                return _answer(
                    {
                        "table": name,
                        "split": split,
                        "counts": dict(Counter(row[at] for row in held["rows"])),
                    }
                )
            return _answer(
                {
                    "table": name,
                    "columns": held["columns"],
                    "rows": held["rows"][:20],
                    "total": len(held["rows"]),
                }
            )

        async def queries(request: Request) -> JSONResponse:
            said = json.loads(await request.body() or b"{}")
            held = self.tables.get(str(said.get("table", "")))
            if held is None:
                return _answer({"detail": "Name a loaded table."}, 404, "error")
            columns = held["columns"]
            group_by = str(said.get("group_by", ""))
            measure = str(said.get("measure", "count"))
            if group_by not in columns:
                return _answer(
                    {"detail": f"group_by is one of {', '.join(columns)}."},
                    400,
                    "error",
                )
            groups: Dict[Any, List[List[Any]]] = defaultdict(list)
            for row in held["rows"]:
                groups[row[columns.index(group_by)]].append(row)
            result = []
            for key, rows in sorted(groups.items()):
                if measure == "count":
                    value: Any = len(rows)
                elif measure.startswith("rate:"):
                    # The share of rows whose step is the one named: rate:activated.
                    step = measure.split(":", 1)[1]
                    value = round(
                        sum(1 for r in rows if r[columns.index("step")] == step)
                        / len(rows),
                        3,
                    )
                else:
                    return _answer(
                        {"detail": "measure is count or rate:<step>."}, 400, "error"
                    )
                result.append({group_by: key, measure: value})
            return _answer({"rows": result})

        return Starlette(
            routes=[
                Route("/tables", tables),
                Route("/tables/{table}", table, methods=["GET", "POST"]),
                Route("/queries", queries, methods=["POST"]),
            ]
        )

    def hosts(self) -> List[Tuple[str, str, Any]]:
        return [
            ("metrics.mock", "rest-json", self._metrics()),
            ("survey.mock", "rest-json", self._survey()),
            ("warehouse.mock", "rest-json", self._warehouse()),
        ]


def worlds() -> List[Any]:
    """The worlds of this module: the product's data."""
    return [ProductData()]
