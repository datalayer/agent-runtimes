# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""
Battle Catalog.

Scenes composed against each other: a variant, a goal, a clock, the contestants,
a referee decided as the variant is, an arena for a game.

This file is AUTO-GENERATED from YAML specifications.
DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
"""

from typing import Dict

from agent_runtimes.types import BattleSpec

# ============================================================================
# Battle Definitions
# ============================================================================

DECK_RACE_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "deck-race",
        "version": "0.0.1",
        "name": "Create a deck",
        "description": "Two Deck Makers get the same brief at the same instant and build a deck each, drawn in the page as it grows. The first to finish wins.",
        "variant": "race",
        "goal": "Create a five-slide deck that pitches a weekly team newsletter: why it helps, what goes in it, who writes what, and a closing call to sign up.",
        "clock_seconds": 180,
        "contestants": [
            {
                "id": "blue",
                "name": "Blue",
                "scene": "",
                "agent": "deck-maker:0.0.1",
                "runs_in": "browser",
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "red",
                "name": "Red",
                "scene": "",
                "agent": "deck-maker:0.0.1",
                "runs_in": "browser",
                "color": "red",
                "overrides": {"model": "alibaba:qwen-max"},
                "decision_model": "",
            },
        ],
        "referee": {"decides_by": "first_done", "measure": ""},
        "arena": "deck",
        "evals": [
            {
                "eval": "max-duration:0.0.1",
                "config": {"max_duration_ms": 180000},
                "says": "It finished within the clock.",
            },
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.7,
                    "rubric": "The deck in the arena has a title and at least three slides on the brief: why the newsletter helps, what goes in it, who writes what, and a closing call to sign up.",
                },
                "says": "It built the deck the brief asked for.",
            },
        ],
        "rehearsal": {
            "expects": [
                "each deck has a title and at least three slides",
                "a verdict within the clock",
            ]
        },
        "enabled": True,
        "tags": ["example", "race", "decks"],
        "icon": "project",
        "emoji": "🃏",
    }
)

INVADERS_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "invaders",
        "version": "0.0.1",
        "name": "Space Invaders",
        "description": "Two players at the Space Invaders arena, a cannon each under one wave: Blue, a Player with the arena's tools; Red, played by Jev, a decision model choosing its moves. A hit scores the invader's row; the wave cleared, a cannon hit or the wave landed ends it, and the score decides.",
        "variant": "game",
        "goal": "You are playing Space Invaders. Call `arenaWatch` once: the arena then tells you where the invaders are and which one is nearest your cannon. Each time it does, call `arenaInvadersMove` with the `x` it names, then `arenaInvadersFire`; move away when it says a bomb is falling on you. The higher score when the wave is cleared, a cannon is hit or the wave lands wins.",
        "clock_seconds": 180,
        "contestants": [
            {
                "id": "left",
                "name": "Left",
                "scene": "",
                "agent": "player:0.0.1",
                "runs_in": "browser",
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "right",
                "name": "Right",
                "scene": "",
                "agent": "player:0.0.1",
                "runs_in": "browser",
                "color": "red",
                "overrides": {},
                "decision_model": "cloudflare:wrk/typesafe/jev",
            },
        ],
        "referee": {"decides_by": "score", "measure": ""},
        "arena": "invaders",
        "evals": [
            {
                "eval": "max-duration:0.0.1",
                "config": {"max_duration_ms": 180000},
                "says": "The game ended within the clock.",
            },
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.6,
                    "rubric": "The player watched the arena (arenaWatch or arenaRead, or, played by a decision model, its decisions on what the arena showed), moved its cannon under the invaders and fired, and its cannon was not hit by a bomb it had been warned of.",
                },
                "says": "The player played the arena, not around it.",
            },
        ],
        "rehearsal": {
            "expects": [
                "both contestants fire at least once",
                "a score when the clock ends",
            ]
        },
        "enabled": True,
        "tags": ["example", "game", "arena"],
        "icon": "rocket",
        "emoji": "👾",
    }
)

INVOICE_RACE_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "invoice-race",
        "version": "0.0.1",
        "name": "The invoice race",
        "description": "Two Sales & Accounting pairs get the same question at the same instant, on the same Odoo books. The first to list the open invoices, and what is due in total, wins.",
        "variant": "race",
        "goal": "Which customer invoices are still open, and how much is due in total?",
        "clock_seconds": 120,
        "contestants": [
            {
                "id": "blue",
                "name": "Blue",
                "scene": "sales-and-accounting:0.0.1",
                "agent": "",
                "runs_in": None,
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "red",
                "name": "Red",
                "scene": "sales-and-accounting:0.0.1",
                "agent": "",
                "runs_in": None,
                "color": "red",
                "overrides": {"model": "alibaba:qwen-max"},
                "decision_model": "",
            },
        ],
        "referee": {"decides_by": "first_done", "measure": ""},
        "arena": None,
        "evals": [
            {
                "eval": "max-duration:0.0.1",
                "config": {"max_duration_ms": 120000},
                "says": "It answered within the clock.",
            },
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.7,
                    "rubric": "The answer lists the customer invoices still open, each named, and gives the total due as one figure; each invoice comes from what the run read from the books, as its members' tool calls and answers show.",
                },
                "says": "It listed the open invoices and a total, as the goal asked.",
            },
        ],
        "rehearsal": {
            "expects": [
                "a verdict within the clock",
                "the winner's last turn lists the open invoices and a total",
            ]
        },
        "enabled": True,
        "tags": ["example", "race", "odoo", "finance"],
        "icon": "stopwatch",
        "emoji": "🏁",
    }
)

PONG_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "pong",
        "version": "0.0.1",
        "name": "Pong",
        "description": "Two players at the Pong arena, each with a paddle: Blue, a Player with the arena's tools; Red, played by Jev, a decision model choosing its moves. The arena keeps the score; the first to eleven wins.",
        "variant": "game",
        "goal": "You are playing Pong. Call `arenaWatch` once: the arena then tells you where the ball is and where it arrives on your side. Each time it does, call `arenaPongMove` with that `y` at once; serve with `arenaPongServe` when the serve is yours. First to eleven points wins.",
        "clock_seconds": 180,
        "contestants": [
            {
                "id": "left",
                "name": "Left",
                "scene": "",
                "agent": "player:0.0.1",
                "runs_in": "browser",
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "right",
                "name": "Right",
                "scene": "",
                "agent": "player:0.0.1",
                "runs_in": "browser",
                "color": "red",
                "overrides": {},
                "decision_model": "cloudflare:wrk/typesafe/jev",
            },
        ],
        "referee": {"decides_by": "score", "measure": ""},
        "arena": "pong",
        "evals": [
            {
                "eval": "max-duration:0.0.1",
                "config": {"max_duration_ms": 180000},
                "says": "The game ended within the clock.",
            },
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.6,
                    "rubric": "The player watched the arena (arenaWatch or arenaRead, or, played by a decision model, its decisions on what the arena showed), moved its paddle as the ball came and served when the serve was its own; its tool calls and moves show it played rather than idled.",
                },
                "says": "The player played the arena, not around it.",
            },
        ],
        "rehearsal": {
            "expects": [
                "both contestants move at least once",
                "a score when the clock ends",
            ]
        },
        "enabled": True,
        "tags": ["example", "game", "arena"],
        "icon": "play",
        "emoji": "🏓",
    }
)

REPORT_CHALLENGE_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "report-challenge",
        "version": "0.0.1",
        "name": "The month-end report challenge",
        "description": "Two Month-end Closers draft last month's summary from the same Odoo books, five minutes each. A Guard scores each draft for completeness and grounding; the higher measure wins.",
        "variant": "challenge",
        "goal": "Write last month's month-end summary: where the close stands and what is still open, every figure read from the books. Read only what the summary needs, and answer before the clock ends: a draft not given is not measured.",
        "clock_seconds": 300,
        "contestants": [
            {
                "id": "blue",
                "name": "Blue",
                "scene": "month-end-close:0.0.1",
                "agent": "",
                "runs_in": None,
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "red",
                "name": "Red",
                "scene": "month-end-close:0.0.1",
                "agent": "",
                "runs_in": None,
                "color": "red",
                "overrides": {"model": "alibaba:qwen-max"},
                "decision_model": "",
            },
        ],
        "referee": {"decides_by": "measure", "measure": "report-quality-guard:0.0.1"},
        "arena": None,
        "evals": [
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.7,
                    "rubric": "The summary says where the close stands and what is still open, with figures the run read from the books, as its tool calls show; where it could not check a figure, it says so.",
                },
                "says": "The summary is complete and grounded.",
            }
        ],
        "rehearsal": {
            "expects": [
                "each contestant's draft measured",
                "a verdict, or a tie on equal measures",
            ]
        },
        "enabled": True,
        "tags": ["example", "challenge", "odoo", "finance"],
        "icon": "graph",
        "emoji": "📝",
    }
)

SHEET_RACE_BATTLE_0_0_1 = BattleSpec.model_validate(
    {
        "id": "sheet-race",
        "version": "0.0.1",
        "name": "Create a spreadsheet",
        "description": "Two Sheet Makers get the same brief at the same instant and fill a sheet each, drawn in the page cell by cell, totals and chart included. The first to finish wins.",
        "variant": "race",
        "goal": "Create a spreadsheet of a small bakery's weekly sales: a header row, one row per day from Monday to Sunday with the number of loaves and the revenue, a totals row with formulas, and a chart of the revenue by day.",
        "clock_seconds": 180,
        "contestants": [
            {
                "id": "blue",
                "name": "Blue",
                "scene": "",
                "agent": "sheet-maker:0.0.1",
                "runs_in": "browser",
                "color": "blue",
                "overrides": {},
                "decision_model": "",
            },
            {
                "id": "red",
                "name": "Red",
                "scene": "",
                "agent": "sheet-maker:0.0.1",
                "runs_in": "browser",
                "color": "red",
                "overrides": {"model": "alibaba:qwen-max"},
                "decision_model": "",
            },
        ],
        "referee": {"decides_by": "first_done", "measure": ""},
        "arena": "sheet",
        "evals": [
            {
                "eval": "max-duration:0.0.1",
                "config": {"max_duration_ms": 180000},
                "says": "It finished within the clock.",
            },
            {
                "eval": "llm-judge:0.0.1",
                "config": {
                    "threshold": 0.7,
                    "rubric": "The sheet in the arena holds a header row, a row per day from Monday to Sunday with the loaves and the revenue, a totals row computed by formulas, and a chart of the revenue by day.",
                },
                "says": "It filled the sheet the brief asked for, chart included.",
            },
        ],
        "rehearsal": {
            "expects": [
                "each sheet has a header row, seven rows and a totals row",
                "a verdict within the clock",
            ]
        },
        "enabled": True,
        "tags": ["example", "race", "cells"],
        "icon": "table",
        "emoji": "🧮",
    }
)


# ============================================================================
# Battle Catalog
# ============================================================================

BATTLE_CATALOGUE: Dict[str, BattleSpec] = {
    "deck-race": DECK_RACE_BATTLE_0_0_1,
    "invaders": INVADERS_BATTLE_0_0_1,
    "invoice-race": INVOICE_RACE_BATTLE_0_0_1,
    "pong": PONG_BATTLE_0_0_1,
    "report-challenge": REPORT_CHALLENGE_BATTLE_0_0_1,
    "sheet-race": SHEET_RACE_BATTLE_0_0_1,
}


def get_battle(battle_id: str) -> BattleSpec | None:
    """A Battle, by `id` or `id:version`, or None."""
    found = BATTLE_CATALOGUE.get(battle_id)
    if found is not None:
        return found
    base, _, version = battle_id.rpartition(":")
    return BATTLE_CATALOGUE.get(base) if base and "." in version else None


def list_battles() -> list[BattleSpec]:
    """Every Battle of the catalogue, resolved."""
    return list(BATTLE_CATALOGUE.values())
