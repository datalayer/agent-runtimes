# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents on Datalayer: `agent ls`.

Reads ``GET /api/runtimes/v1/agents`` (`AgentClient.list_agents`), the
Operator's `Agent` objects, and keeps yours (the Operator says `access:
owner`): never an agent shared with you, nor another account's public one
such as the Operator's always-on demos (the user, 5 December 2026). Each with its
uid, name, phase (draft, running, paused, stopped), where it runs and who it
is billed to. ``--phase`` lists one phase only. A refusal is a sentence on
standard error and the command exits 1.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import typer

from agent_runtimes.client.agent_client import AGENT_PHASES, AgentRefusedError
from agent_runtimes.commands.runtimes import (
    _API_KEY,
    _IAM_URL,
    _RUNTIMES_URL,
    _json_option,
    _make_client,
    _markdown_table,
    _print_json,
    _refuse,
    console,
)


#: Where the agents' pages are, unless DATALAYER_UI_URL says another.
SITE_URL = "https://datalayer.ai"


def page_of(uid: str) -> str:
    """The agent's page on the site: its run."""
    import os

    base = (os.environ.get("DATALAYER_UI_URL") or SITE_URL).rstrip("/")
    return f"{base}/agents/my/{uid}/run"


def billed_to(agent: Mapping[str, Any]) -> str:
    """Who an agent is billed to, in words: its handle (or uid) and the kind of account."""
    entity = (agent.get("launch") or {}).get("billing_entity") or {}
    who = str(entity.get("handle") or entity.get("uid") or "")
    kind = str(entity.get("type") or "")
    return f"{who} ({kind})" if who and kind else who


def row_of(agent: Mapping[str, Any]) -> Dict[str, Any]:
    """An agent as `agent list` says it."""
    launch = agent.get("launch") or {}
    return {
        "uid": str(agent.get("uid") or ""),
        "name": str(agent.get("name") or ""),
        "phase": str(agent.get("phase") or ""),
        "engine": str((launch.get("engine") or {}).get("name") or ""),
        "billed_to": billed_to(agent),
        "always_on": bool(agent.get("always_on")),
        "access": str(agent.get("access") or ""),
    }


def own_agents(agents: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The agents the caller owns, as the Operator says it (`access: owner`)."""
    return [agent for agent in agents if agent.get("access") == "owner"]


def print_rows(rows: list[Dict[str, Any]]) -> None:
    """The agents as a table; each UID opens the agent's page, where a terminal draws links."""
    from rich.text import Text

    names = ("UID", "Name", "Phase", "Engine", "Billed to")
    cells = [
        (row["uid"], row["name"], row["phase"], row["engine"], row["billed_to"])
        for row in rows
    ]
    header, rule, *lines = _markdown_table(names, cells)
    console.print(header, markup=False, highlight=False)
    console.print(rule, markup=False, highlight=False)
    for line, row in zip(lines, rows):
        text = Text(line)
        start = line.index(row["uid"])
        text.stylize(f"link {page_of(row['uid'])}", start, start + len(row["uid"]))
        console.print(text, highlight=False)


def list_agents_command(
    phase: Optional[str] = typer.Option(
        None,
        "--phase",
        help="Only the agents in this phase: draft, running, paused or stopped.",
    ),
    as_json: bool = _json_option("the agents"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Your agents on Datalayer: uid, name, phase, engine, billed to.

    Yours only: not those shared with you, nor the demos. The phase is the Operator's: draft
    (never launched), running, paused or stopped. With --phase, one phase
    only.
    """
    said = str(phase or "").strip().lower()
    if said and said not in AGENT_PHASES:
        _refuse(f"An agent's phase is one of {', '.join(AGENT_PHASES)}.")
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        agents = client.list_agents(phase=said or None)
    except AgentRefusedError as refused:
        _refuse(f"Your agents could not be listed: {refused.reason}")
        return
    rows = [row_of(agent) for agent in own_agents(agents)]
    if as_json:
        _print_json({"agents": rows})
        return
    if not rows:
        console.print(
            f"No agent of yours is {said}."
            if said
            else "No agent of yours on Datalayer.",
            markup=False,
        )
        return
    print_rows(rows)
