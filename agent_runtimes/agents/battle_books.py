# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The demo books, for a catalogue Battle played on them.

Two Battles of the catalogue race scenes on Odoo books — the invoice race
(Sales & Accounting) and the month-end report challenge (Month-end Close) —
whose members reach the gateway's ``odoo-accounting`` toolset. A visitor
plays them signed out, and the nightly rehearsal plays them too, on the
always-on runtimes of the members' deployments.

**The key.** A runtime may be given a key of the account that keeps the demo
books (``DATALAYER_BATTLE_BOOKS_API_KEY``): the gateway reads the Odoo
credentials from that account's secrets, so the key reaches those books and
no other. It is taken out of the environment as the runtime starts
(:func:`take_books_key`), so that nothing started from it — an MCP server's
process, a command, a sandbox — inherits it; held, so that it is withheld
from whatever the model reads; never logged.

**Who reaches the books with it.** A run of a catalogue Battle's member
only: the visitor's token names the Battle (ai-inference's ``battle``,
verified at ``whoami``), the gate marks the run with it
(:func:`agent_runtimes.agents.visitors.battle_of_the_run`), and only the
gateway's Odoo servers the Battle's scenes connect to are reached with the
key, read only as every visitor's run is (`visitors.visitor_refusal`). A
runtime given no key keeps its own rule: it reaches the books as its
deployment's principal, its owner's, which it serves to visitors already.

A public demo that reads the same books (the Accountant's) is an always-on
agent like any other: on its own runtime it reaches them as its deployment's
principal, with its owner's grants, and its visitors only read.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Optional

logger = logging.getLogger(__name__)

__all__ = [
    "BOOKS_KEY_ENV",
    "books_bearer",
    "books_key",
    "books_servers_of",
    "forget_books_key",
    "is_books_server",
    "take_books_key",
]

#: The variable the deployment gives the key in: read once, then taken out of the environment.
BOOKS_KEY_ENV = "DATALAYER_BATTLE_BOOKS_API_KEY"

_LOCK = threading.Lock()
_KEY: dict[str, str] = {}


def take_books_key() -> str:
    """The books key, taken out of the environment the first time; ``""`` when none is given."""
    from agent_runtimes.guardrails.credentials import hold

    with _LOCK:
        if "key" not in _KEY:
            _KEY["key"] = (os.environ.pop(BOOKS_KEY_ENV, "") or "").strip()
        key = _KEY["key"]
    if key:
        hold(key)
    return key


def books_key() -> str:
    """The books key this runtime holds, ``""`` for none."""
    return take_books_key()


def forget_books_key() -> None:
    """Forget the key (tests, and a runtime handing it back)."""
    with _LOCK:
        _KEY.clear()


def is_books_server(server_id: str) -> bool:
    """Whether a server of the catalogue is one of the gateway's Odoo toolsets (``odoo-accounting``)."""
    from agent_runtimes.mcp.catalog_mcp_servers import get_catalog_server
    from agent_runtimes.mcp.datalayer_gateway import gateway_query

    if not gateway_query(server_id):
        return False
    server = get_catalog_server(server_id)
    return server is not None and "odoo" in (server.tags or [])


def _base(ref: str) -> str:
    return str(ref or "").split(":", 1)[0]


def books_servers_of(battle: str) -> frozenset[str]:
    """The gateway's Odoo servers a catalogue Battle's contestants connect to; none for any other Battle."""
    from agent_runtimes.specs.battles import get_battle
    from agent_runtimes.specs.catalogue import get_catalogue_agent
    from agent_runtimes.specs.scenes import get_scene_spec

    spec = get_battle(battle) if battle else None
    if spec is None:
        return frozenset()
    apps: list[str] = []
    for contestant in spec.contestants:
        if contestant.agent:
            apps.append(contestant.agent)
        scene = get_scene_spec(contestant.scene) if contestant.scene else None
        if scene is not None:
            apps.extend(member.agent for member in scene.cast if member.agent)
    servers: set[str] = set()
    for ref in apps:
        app = get_catalogue_agent(ref)
        for connection in (app.mcp_servers if app else None) or []:
            server = _base(connection.server)
            if is_books_server(server):
                servers.add(server)
    return frozenset(servers)


def books_bearer(server_id: str) -> Optional[str]:
    """The bearer a gateway server is reached with in the run under way, as a Battle decides it.

    - The run plays a catalogue Battle whose scenes connect to this Odoo
      server, and the runtime holds the books key: the key.
    - Otherwise ``None``: the run's own rule holds.
    """
    from agent_runtimes.agents.visitors import battle_of_the_run

    battle = battle_of_the_run()
    key = books_key() if battle else ""
    if key and server_id in books_servers_of(battle):
        return key
    return None
