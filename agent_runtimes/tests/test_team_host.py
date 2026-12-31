# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""This runtime as the host of a team's mentions (`sessions.team_host`).

agent-teams routes the mentions and holds no session: it finds this runtime
through the entry point this distribution declares, and asks it only what
`agent_teams.mentions.host.Host` names.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

from agent_teams.mentions.host import HOST_GROUP, Host

from agent_runtimes.sessions.team_host import RuntimeHost, host


def test_the_distribution_declares_this_runtime_as_the_host() -> None:
    project = tomllib.loads(
        (Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    assert project["entry-points"][HOST_GROUP] == {
        "agent-runtimes": "agent_runtimes.sessions.team_host:host"
    }
    assert isinstance(host(), RuntimeHost) and host() is host()


def test_it_answers_everything_agent_teams_asks() -> None:
    asked = {
        name
        for name in (*vars(Host), *Host.__annotations__)
        if not name.startswith("_")
    }
    assert asked
    # A turn is told at the team route and answered through the team tools
    # (`sessions.team_turns`): the host is asked for no turn over A2A, and
    # for no card of one.
    told_elsewhere = {"card_app", "mention_turn"}
    assert not any(hasattr(RuntimeHost, name) for name in told_elsewhere)
    assert (
        sorted(
            name for name in asked - told_elsewhere if not hasattr(RuntimeHost, name)
        )
        == []
    )


def test_what_it_answers_is_this_runtime_s_own() -> None:
    from agent_runtimes.agents.external_turns import TURN_EVENT
    from agent_runtimes.agents.sessions import SAID_KEY
    from agent_runtimes.sessions.said import SaidRefused

    served = host()
    assert (served.said_key, served.turn_event) == (SAID_KEY, TURN_EVENT)
    assert served.listen_refused is SaidRefused
    key = "sk-ant-api03-" + "x" * 90
    assert key not in served.redact(f"use {key}")
    assert served.is_served_here("01JNOTHERE0000000000000000") is False


def test_naming_the_host_loads_none_of_its_plumbing() -> None:
    code = (
        "import sys\n"
        "from agent_runtimes.sessions.team_host import host\n"
        "host()\n"
        "print(sorted(m for m in ('agent_teams.mentions.relay', "
        "'agent_runtimes.agents.sessions', 'agent_runtimes.sessions.mentioned', "
        "'agent_runtimes.routes.agentspecs') if m in sys.modules))\n"
    )
    ran = subprocess.run(  # noqa: S603 - this interpreter, this code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert ran.stdout.strip() == "[]"
